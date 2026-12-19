# Data changes and returned rows

Keep [jOOQ INSERT](https://www.jooq.org/doc/3.21/manual/sql-building/sql-statements/insert-statement/), [UPDATE](https://www.jooq.org/doc/3.21/manual/sql-building/sql-statements/update-statement/) and [DELETE](https://www.jooq.org/doc/3.21/manual/sql-building/sql-statements/delete-statement/) step order on both `Dsl` and `DslContext`. Each mutable query variant freezes into the same node as the fluent form. Bind the target occurrence once. Give source SELECTs, conflict predicates, excluded rows, assignments and RETURNING their own visibility rules. Each test starts from the [shared fixture](queries.md).

## Insert sources

| Chain | Compilation rule |
| --- | --- |
| InsertInto(table, fields…), Columns, Values, ValuesOfRows, ValuesOfRecords | Preserve column order. Check degree, target membership, writeability, per-slot conversion and null/default semantics for each row before dispatch. Use one multi-row VALUES statement. Reject a missing source. |
| Set, SetNull, Set(record), maps and NewRecord | Distinguish an omitted column, a default, a supplied null and a value. Translate record state according to the configured dirty-tracking policy. Resolve string map keys against one table. Reject ambiguous, unknown, generated and duplicate targets. Preserve deterministic evaluation and bind order. |
| DefaultValues | Emit `INSERT INTO a DEFAULT VALUES`. On the fixture `RETURNING id,n` gives `(4,NULL)`. SQLite disallows UPSERT on this source and a per-cell `DEFAULT` token in VALUES. Omit a column defaulted across every row. For mixed defaults use a proven equivalent from trusted schema metadata or require an explicit atomic batch with compatible trigger, conflict and result semantics. |
| Select, With and WithRecursive | Validate source projection degree after star expansion. Attach the CTE to its consumer. A SELECT with no WHERE followed by ON CONFLICT needs an explicit `WHERE 1` to remove join ambiguity. For a compound, sorted or limited source wrap it as a derived table and add the predicate in the wrapper. |
| InsertQuery | Map AddValue, AddRecord, NewRecord, SetSelect, SetDefaultValues, conflict setters and SetReturning to the same validators as above. Read GetReturnedRecord and GetReturnedRecords only from the completed execution. A reused builder must not retain a stale result after a failure or no-op. |

Follow the [SQLite INSERT grammar](https://sqlite.org/lang_insert.html). The direct probe `INSERT INTO a(id) SELECT p FROM b ON CONFLICT(id) DO NOTHING` failed near DO. A real predicate `WHERE p IS NOT NULL` resolves parsing and leaves all three parent rows unchanged. The Java reference emits a tautology for a missing predicate. Including the orphan null in the source would generate a fresh INTEGER PRIMARY KEY.

## Conflict actions

```java
ctx.insertInto(a, id, n).values(1, "z").values(4, "d")
   .onConflict(id).doUpdate().set(n, excluded(n))
   .returningResult(id, n).fetch();
```

```csharp
await ctx.InsertInto(a, id, n).Values(1L, "z").Values(4L, "d")
    .OnConflict(id).DoUpdate().Set(n, Excluded(n))
    .ReturningResult(id, n).FetchAsync();
```

The independent control must return the bag `{(1,'z'),(4,'d')}` and leave ids 2 and 3 untouched. The portable bind sequence is `[1,'z',4,'d']`. Host rendering applies its declared transport conversions.

```sql
INSERT INTO a(id,n) VALUES(?,?),(?,?)
ON CONFLICT(id) DO UPDATE SET n=excluded.n
RETURNING id,n;
```

- Preserve both WHERE positions of [ON CONFLICT](https://www.jooq.org/doc/3.21/manual/sql-building/sql-statements/insert-statement/insert-on-conflict/). The index predicate identifies a partial unique index and must match its definition. Require a trusted schema expression for a constant needed in the target predicate. The update predicate can compare existing and excluded values. If false, the conflicting row is unchanged and absent from RETURNING.
- Resolve `OnConflictOnConstraint` from a named unique key or its immutable schema descriptor into key expressions, collation and predicate. SQLite lacks the named constraint syntax. Unknown keys and ambiguous partial predicates fail before writing. The targetless action may only appear last in a chain of [SQLite UPSERT clauses](https://sqlite.org/lang_upsert.html). Process each proposed row independently and use its first matching action.
- Lower `OnConflictDoNothing` and `OnDuplicateKeyIgnore` to a targetless DO NOTHING. Lower `OnDuplicateKeyUpdate` to a targetless DO UPDATE SET. Keep the separate [SQLite conflict algorithms](https://sqlite.org/lang_conflict.html) ROLLBACK, ABORT, FAIL, IGNORE and REPLACE distinct. REPLACE can delete an existing row and fire cascading effects. IGNORE can suppress non-unique violations. Neither substitutes for UPSERT.
- `SetAllToExcluded` enumerates supplied writable columns. `SetNonKeyToExcluded` removes columns of any known unique key, `SetNonPrimaryKeyToExcluded` removes primary key columns, and `SetNonConflictingKeyToExcluded` removes the resolved conflict key columns. Resolve against the actual inserted column list, including the SET form. An empty update list requires an explicit alternative action.
- Create a unique index on `n`. Insert `(4,'z'),(5,'z')` with conflict target id. The independent control raises a uniqueness error and neither row persists. Also test a violation introduced by the DO UPDATE branch, duplicate proposed keys, null unique fields, a partial index and a foreign-key failure at commit.

## Update, delete and key selection

```java
ctx.update(a).set(n, "z").orderBy(id).limit(1).returningResult(id, n).fetch();
```

```csharp
await ctx.Update(a).Set(n, "z").OrderBy(id).Limit(1).ReturningResult(id, n).FetchAsync();
```

The probe changed only id 1 and returned `(1,'z')`. Its Java SQL used a rowid subquery. Generalize it with a verified key. Do not depend on the optional SQLite UPDATE/DELETE LIMIT build flag.

1. Resolve scalar and row assignments, including row subqueries. Render bare target columns on the SET left side. Evaluate right sides against the old row in one [UPDATE](https://sqlite.org/lang_update.html). Verify a two-column swap, a zero-row subquery and correlated reads. Test both target aliases and source aliases in self-joins.
2. Lower `Update(...).From(...)` to native UPDATE FROM. If several source rows match the same target SQLite chooses one arbitrarily. Never assert a specific winner without a unique source. Derive `s(p,v)` via `SELECT p,max(x) FROM b GROUP BY p`, join by `s.p=a.id` and assign `CAST(s.v AS TEXT)`. Require the returned bag `{(1,'2'),(2,NULL)}`. Preserve id 3. For an update join move the inner source and join predicate together only when target membership and source multiplicity agree.
3. For [DELETE](https://sqlite.org/lang_delete.html) USING express the source as a correlated EXISTS. Place predicates referencing source symbols in the correlated scope. The direct control `DELETE FROM a WHERE EXISTS (SELECT 1 FROM b WHERE p=a.id) RETURNING id` removes 1 and 2 once each. An absent join condition still requires a non-empty source. Preserve outer-join null extension when constructing a source relation.
4. For ORDER BY and LIMIT select the affected target keys inside the same statement, then update or delete only those keys. For USING or FROM with duplicate matches select distinct target identities **before** limiting. Preserve source values needed for assignments, via a keyed source with one selected row per target. Use materialization where needed to avoid reading already changed values. Order controls membership only. Require a non-null unique tuple or an accessible rowid on a rowid table. Verify `rowid`, `oid` and `_rowid_` have not been shadowed. A nullable composite primary key on an ordinary rowid table is insufficient. Fail an unprovable rewrite.
5. Use tuple membership for composite keys. On `CREATE TABLE t(u TEXT,v INTEGER,n TEXT,PRIMARY KEY(u,v)) WITHOUT ROWID` with `('k',1,'a'),('k',2,'b')`, deleting the first row by descending n must return `('k',2)` and leave `('k',1,'a')`. Exercise the same pattern for a key-changing UPDATE, limit zero and a predicate matching nothing.
6. Preserve explicit full-table UPDATE and DELETE. Apply configured missing-WHERE guards after dynamic omission and before dispatch. A caller's explicit true predicate remains observable. `Truncate` and `TruncateTable` lower to a full DELETE as observed. Preserve triggers, checks, foreign keys and AUTOINCREMENT history. Reject unsupported restart-identity or cascade modifiers.

General [MERGE](https://www.jooq.org/doc/3.21/manual/sql-building/sql-statements/merge-statement/) is outside SQLite grammar. Record-level merge and BatchMerge can use key-based UPSERT when their match, key update, omission, version checking and action semantics coincide. A joined MERGE involving source-only deletes or several conditional actions cannot become a sequence of independent writes. Unsupported forms require an explicit capability result. They cannot count as positive SQLite cases.

## RETURNING and atomicity

Use native [SQLite RETURNING](https://sqlite.org/lang_returning.html) for INSERT, UPDATE and DELETE. `Returning()` or `Returning(fields)` yields a table record with known loaded slots. `ReturningResult(...)` yields an ordered projection with the same degree and mapping rules as SELECT. Project only target-visible expressions and unqualify target references in the RETURNING scope. Preserve real inner subquery qualification. The probes rejected both a target alias `RETURNING u.id` and an UPDATE FROM source `RETURNING s.v`. Reject top-level aggregates, windows, forbidden virtual-table variants, DML inside a returning CTE body and other unsupported placements.

The [jOOQ RETURNING documentation](https://www.jooq.org/doc/3.21/manual/sql-building/sql-statements/insert-statement/insert-returning/) and [pinned implementation](https://github.com/jOOQ/jOOQ/blob/3c58109e7ab69772de75e640852935ee7e284177/jOOQ/src/main/java/org/jooq/impl/AbstractDMLQuery.java#L1047) need separate tests. Default OSS rendering omitted INSERT RETURNING in the example and retained UPDATE and DELETE RETURNING. Compare the native profile using `FetchTriggerValuesAfterReturning.NEVER`. The legacy INSERT path re-reads by last insert rowid, which can point to a different row after an upsert. Require the correct affected rows even when the default Java result diverges.

```sql
CREATE TRIGGER a_up AFTER UPDATE OF n ON a WHEN NEW.n='z'
BEGIN UPDATE a SET n=upper(NEW.n) WHERE id=NEW.id; END;
INSERT INTO a(id,n) VALUES(2,'z')
ON CONFLICT(id) DO UPDATE SET n=excluded.n RETURNING id,n;
SELECT id,n FROM a WHERE id=2;
```

On both control engines RETURNING produced `(2,'z')` and the subsequent read produced `(2,'Z')`. Trigger side effects do not add returned rows. A requested post-trigger refresh requires an explicit key and a host scope guaranteeing the read, with no implicit follow-up on an unrelated connection. Never correlate returned rows to input order by position. Drain and dispose the statement before declaring success. Distinguish affected-row count, rows returned, provider metadata, mapping failure and transaction outcome.

Preflight **every** statement and parameter in a batch before the first dispatch. Preserve heterogeneous query order and homogeneous bind-set arity. Loader bulk size controls rows per statement, batch size controls statements per dispatch and commit size controls the transaction. Treat these as independent dimensions. Enforce a host's limits after expansion. An oversized atomic operation cannot silently become two commits. Test cancellation before dispatch, duplicate-key failure in the middle, callback exceptions, per-row loader failures and uncertain outcomes after dispatch under the [transaction contract](../runtime/transactions.md).
